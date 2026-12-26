"""Screenshots, the UI/UX review of a demo version and the finish gate (docs/design-studio.md).

    shots     Chromium renders every screen x state at 360 px, an open iPhone (951 x 669, light only) and desktop, light and dark (design_shots.py)
    review    the seed reviewers `agent-ui` and `agent-ux` read the screenshots, the demo code and the brief and
              answer with findings; two studio jobs of kind `review`, run in parallel
    merge     one cheap job groups the new findings with each other and with the option's changes list (screen + state +
              element + meaning): a duplicate bumps the item it repeats, a duplicate of a rejected one is dropped, one of
              an applied one reopens it; if the job fails the word-overlap matcher does it
    findings  items on the option's changes list (`source` ui / ux, a severity, status `proposed`; design_changes.py)
    decide    approve (the change is sent by the next Apply), reject with a one-line reason, which is written into the
              brief as "Decided: ..." so nobody raises it again, or carry it into the dev tickets
    screens   each screen of the brief is approved on its own (design_approvals.py); an approved screen is frozen, and
              a later round reviews only the unapproved screens whose screenshots changed (#612)
    gate      "Finish design" needs every screen approved (or not needed), no approved change waiting, no job running

The reviewers have no browser: the images reach them through the Read tool (it shows PNGs). A review is a background
task like a build; its jobs count toward the run budget and `_sweep` frees the hold of an interrupted one."""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import shutil
import tempfile
import threading
import uuid
from importlib import resources
from pathlib import Path
from typing import Any

from .models import HAIKU as _M_HAIKU, SONNET as _M_SONNET
from . import design_approvals as da
from . import design_auto_review as aur
from . import design_assumptions as das
from . import design_changes as dc
from . import design_docs as dd
from . import design_documents as ddoc
from . import design_rules as rules
from . import design_screens as dsc
from . import design_selfcheck as sc
from .agents import load_agent_meta, parse_frontmatter, strip_frontmatter
from .design_brief import (
    CARRY_HEADING, DECIDED_HEADING, LEFT_OUT_REASON, clip, coder_decides_surface, decided_line, old_decided_line,
    parse_brief_markdown, unanswered,
)
from .design_build import (
    _ACTIVE, BadPin, DesignBuilder, DesignError, NotFound, NotLatest, OptionBusy, PinClosed, ScreenFrozen, _spawn,
)
from .design_selector import parse_selector
from .design_spec import build_requirements, shotless, shotless_message
from . import design_shots
from .design_facts import check_warnings, load_facts
from .design_shots import all_shot_items, duplicate_state_slugs, has_shots, plan_shots, read_index, take_shots, unreached
from .runtime import design_state as ds
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.paths import TRACE_JSONL
from .runtime.runindex import now_iso
from .runtime.trace import read_trace
from .schemas import (
    Assumption, BulkDecisionRequest, BulkDecisionResult, DecisionRequest, DesignBrief, DroppedChanges, FinishGate, GateBlockerKind, GateItem, MissingShot, Pin,
    ReviewInfo, ReviewState, RunRecord, ScreenRequest, ScreensState, Shot, ShotsState, ShotsStatus,
)
from .studio import _EPS, StudioBudgetExceeded, _parked_step, remaining_usd

log = logging.getLogger("mifal.design_review")

REVIEW_HEADER = "# Design review"
REVIEW_MODEL = _M_SONNET
MERGE_HEADER = "# Design merge"
MERGE_MODEL = _M_HAIKU
#: (max turns, timeout s, cost cap USD) of the merge job
MERGE_LIMITS = (3, 120, 0.25)
#: the notes (the newer wordings) an item keeps, and the size of each
MAX_NOTES = 5
NOTE_CHARS = 600
FINDING_CHARS = 4000
#: (pin source, agent file, what the person calls it)
REVIEWERS = (("ui", "agent-ui.md", "UI"), ("ux", "agent-ux.md", "UX"))
#: (max turns, timeout s, cost cap USD) of each reviewer
REVIEW_LIMITS = (20, 600, 1.5)
MAX_FINDINGS = 15
SEVERITIES = ("blocking", "should_fix", "nice_to_have")
FALLBACK_SELECTOR = "body"

#: `new` is the number of a new finding; `same_as` the id of a list item (`p3`) or `n<k>` of an earlier new finding
MERGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"matches": {"type": "array", "items": {
        "type": "object",
        "properties": {"new": {"type": "integer"}, "same_as": {"type": "string"}},
        "required": ["new", "same_as"],
    }}},
    "required": ["matches"],
}

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": list(SEVERITIES)},
                "summary": {"type": "string"},
                "fix": {"type": "string"},
                "screen": {"type": "string"},
                "state": {"type": "string"},
                "viewport": {"type": "string", "enum": list(ds.SHOT_VIEWPORTS)},
                "theme": {"type": "string", "enum": list(ds.SHOT_THEMES)},
                "selector": {"type": "string"},
            },
            "required": ["severity", "summary", "screen", "viewport", "theme"],
        }},
        "contradictions": rules.CONTRADICTIONS_SCHEMA,
        "shots_opened": {"type": "array", "items": {
            "type": "object",
            "properties": {"screen": {"type": "string"}, "viewport": {"type": "string", "enum": list(ds.SHOT_VIEWPORTS)}},
            "required": ["screen", "viewport"],
        }},
    },
    "required": ["summary", "findings"],
}

#: (ticket, seq, option, version) whose screenshots are being taken by this process (shared with design_approvals)
_SHOTS_ACTIVE = da.SHOTS_ACTIVE
#: shots attached to a reviewer's prompt as images (the rest of the scope is listed by path)
MAX_REVIEW_IMAGES = 24
#: (ticket, seq, option, version, review id) of the reviews this process runs; a `running` one outside it was interrupted
_REVIEWS_ACTIVE: set[tuple[str, int, str, str, str]] = set()


class ReviewRunning(DesignError):
    reason = "review_running"


class OpenChangesMoved(DesignError):
    """The open changes of a screen are not the ones the owner saw in the list (#1413): look at the list again."""

    reason = "open_changes_changed"


class ShotsRunning(DesignError):
    reason = "shots_running"


NO_SHOT_OPENED = "the reviewer opened none of the screenshots it was asked to review"


NO_DESKTOP_OPENED = "the reviewer saw no desktop shot of {screens}"


def opened_shots(jdir: Path, wanted: set[str]) -> set[str]:
    """The wanted shot files the job's trace shows a `Read` of."""
    entries, _ = read_trace(jdir / TRACE_JSONL, 0, 100_000)
    return {
        str((e.input or {}).get("file_path", "")) for e in entries
        if e.kind == "tool_use" and e.tool == "Read" and str((e.input or {}).get("file_path", "")) in wanted
    }


def opened_shot(jdir: Path, wanted: set[str]) -> bool:
    """Whether the job's trace shows a `Read` of one of the wanted shot files."""
    return bool(opened_shots(jdir, wanted))


def shot_path(root: Path, shot: dict[str, Any]) -> Path:
    return root / ds.shot_key(shot["viewport"], shot["theme"], shot["file"])


def coverage_gaps(shots: list[dict[str, Any]], root: Path, seen: set[str]) -> list[tuple[str, str]]:
    """`(screen, viewport)` of every screen in `shots` with a reached shot at that viewport (`desktop`, `360`, `iphone-open`) of which
    the reviewer saw none. `seen`: the paths attached as images or read from the trace."""
    have: dict[tuple[str, str], bool] = {}
    for s in shots:
        if s.get("reached", True):
            key = (str(s["screen"]), str(s["viewport"]))
            have[key] = have.get(key, False) or str(shot_path(root, s)) in seen
    order = {vp: i for i, vp in enumerate(("desktop", "360", "iphone-open"))}
    return sorted((k for k, ok in have.items() if not ok), key=lambda k: (order.get(k[1], 9), k[0]))


def coverage_first(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The reached shots in the order they are attached: one light desktop shot of every screen first, then one light
    360 shot of every screen, then one `iphone-open` shot of every screen, then the rest (light before dark, 360 before
    desktop). Desktop comes first because a
    review that saw no desktop shot of a screen fails: with the 24-image cap, 14 screens fit only this way (#1197)."""
    reached = [s for s in shots if s.get("reached", True)]
    screens = list(dict.fromkeys(str(s["screen"]) for s in reached))
    firsts: list[dict[str, Any]] = []
    for vp in ("desktop", "360", "iphone-open"):
        for screen in screens:
            pick = next((s for s in reached if s["screen"] == screen and s["viewport"] == vp and s["theme"] == "light"), None) or next(
                (s for s in reached if s["screen"] == screen and s["viewport"] == vp), None
            )
            if pick is not None:
                firsts.append(pick)
    rest = sorted((s for s in reached if not any(s is f for f in firsts)), key=lambda s: (s["theme"] != "light", s["viewport"] != "360"))
    return [*firsts, *rest]


def retry_shots(
    shots: list[dict[str, Any]], root: Path, images: list[Path], missing: list[tuple[str, str]], cap: int,
) -> tuple[list[Path], list[str]]:
    """What the second run of a review attaches, and the shots its prompt says it must open. The missing shots go first
    in the attachments, so with `cap` images others fall off the end. Every screen's desktop shot that is not attached
    is named too, or the second run fails on a screen the first run saw (#1197). Without images (`images` empty) the
    reviewer must open them all."""
    ordered = coverage_first(shots)

    def first(key: tuple[str, str]) -> str:
        return str(shot_path(root, next(s for s in ordered if (str(s["screen"]), str(s["viewport"])) == key)))

    names = [first(m) for m in missing]
    attach = list(dict.fromkeys([*(Path(n) for n in names), *images]))[: max(cap, len(names))] if images else []
    attached = {str(p) for p in attach}
    desktop: dict[str, str] = {}
    for s in ordered:
        if s["viewport"] == "desktop":
            desktop.setdefault(str(s["screen"]), str(shot_path(root, s)))
    must = list(dict.fromkeys([*names, *(p for p in desktop.values() if p not in attached)]))
    return attach, must




def _one_line(text: str, limit: int = 200) -> str:
    return " ".join(text.split())[:limit]


# -- repeats and scaffolding ---------------------------------------------------------------------------------

#: a finding repeats an earlier one when this share of their words is the same
REPEAT_THRESHOLD = 0.5
#: findings of earlier reviews that the next review's prompt lists, and the size of that list
HISTORY_MAX_ENTRIES = 60
HISTORY_MAX_CHARS = 8000
DIFF_MAX_LINES = 200
_DIFF_SUFFIXES = {".html", ".css", ".js", ".json", ".svg", ".md", ".txt"}
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
#: the demo's own `#screen=…&state=…` links: always about the scaffolding
_HASH_LINK_RE = re.compile(r"#screen=|&state=|\bhash (?:link|convention|route|routing|navigation)", re.I)
_UNREACHABLE_RE = re.compile(r"unreachable|not reachable", re.I)
#: "unreachable" is about the demo only next to a screen or state (or the `Screen · State` name, or the demo's links)
_SCAFFOLD_CONTEXT_RE = re.compile(r"\b(?:screen|state)s?\b|·|\bdemo\b|\blinks?\b", re.I)
#: ...and never when it is about reaching a control: that is an accessibility finding about the design
_INTERACTION_RE = re.compile(
    r"keyboard|\bfocus|screen[- ]?reader|tab key|tab order|tabbing|\btouch|\bthumb|pointer|\bmouse\b", re.I,
)
_NOT_REACHED_RE = re.compile(r"(?:\bnot|\bnever|n't|\bcannot|\bcan't)\s+(?:be\s+|been\s+)?reach(?:ed|able)?\b", re.I)


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def similarity(a: str, b: str) -> float:
    """Share of words two finding texts have in common (0..1): the flag for "this repeats that"."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def is_scaffold_finding(text: str) -> bool:
    """A finding about a screen or state the demo did not show from its link: a build defect (retake the shots, or ask
    the designer to fix the links), not a finding about the design."""
    if _INTERACTION_RE.search(text):
        return False
    if _HASH_LINK_RE.search(text):
        return True
    unreached = _UNREACHABLE_RE.search(text) or _NOT_REACHED_RE.search(text)
    return bool(unreached and _SCAFFOLD_CONTEXT_RE.search(text))


def _review_no(rid: str) -> int:
    return int(rid[1:]) if rid[1:].isdigit() else 0


def _pin_no(pin_id: str) -> int:
    return int(pin_id[1:]) if pin_id[1:].isdigit() else 0


def _outcome(pin: dict[str, Any]) -> str:
    status, reason = pin.get("status"), _one_line(str(pin.get("reason", "")), 160)
    if status == "rejected":
        return f"rejected: {reason}"
    if status == "applied":
        if pin.get("unverified"):
            return "applied, unverified" + (f": {reason}" if reason else "")
        return "approved and applied" + (f" ({reason})" if reason else "")
    if status == "approved":
        return "approved, not applied yet"
    if status == "carried":
        return "carried into implementation (not rejected)"
    return "undecided"


def _unreached(shots: list[Shot]) -> list[dict[str, str]]:
    """The screens and states (each once) whose shots are the page as it opened."""
    seen: list[dict[str, str]] = []
    for s in shots:
        item = {"screen": s.screen, "state": s.state}
        if not s.reached and item not in seen:
            seen.append(item)
    return seen


def _state_name(screen: str, state: str) -> str:
    return screen + (f" · {state}" if state else "")


def _df_limit() -> int:
    from . import design_finish as df  # a lazy import: design_finish imports this module

    return df.MAX_DOCS_BYTES


def _override_key(screen: str, state: str) -> str:
    return f"{screen}::{state}"


def _why_of(shots: list[Shot], screen: str, state: str) -> str:
    return next((s.why for s in shots if s.screen == screen and s.state == state and not s.reached and s.why), "")


def _unreached_warning(item: dict[str, str], why: str = "") -> str:
    name = _state_name(item["screen"], item["state"])
    return (
        f"The demo did not show {name} from its link (#screen=…&state=…): retake the screenshots or ask the designer to fix the links."
        + (f" ({why})" if why else "")
    )


def _carry_line(pin: dict[str, Any]) -> str:
    fix = clip(str(pin.get("fix", "")))
    return clip(str(pin.get("text", ""))) + (f" — fix: {fix}" if fix else "")


class DesignReview:
    """Companion of `DesignBuilder`: it shares its run, folders and background-task bookkeeping."""

    def __init__(self, builder: DesignBuilder) -> None:
        self.b = builder
        self.studio = builder.studio
        self.project = builder.project
        #: #1135: (ticket, seq, option, version) → (fingerprint of the shots, the docs PR's size plan)
        self._docs_cache: dict[tuple[Any, ...], tuple[tuple[Any, ...], dd.DocsPlan]] = {}
        self._docs_lock = threading.Lock()

    # -- context ---------------------------------------------------------------------------------

    def _brief_for(self, design: Path, option: str, version: str) -> DesignBrief:
        """The brief the version was made from (else the current one)."""
        snap = ds.brief_snapshot_file(design, option, version)
        text = snap.read_text(encoding="utf-8") if snap is not None and snap.is_file() else self.b._brief_text(design)
        return parse_brief_markdown(text)

    def _items(self, design: Path, option: str) -> list[dict[str, Any]]:
        """The option's changes list."""
        return dc.items(design, option)

    def _findings_of(self, design: Path, option: str) -> list[dict[str, Any]]:
        """The review findings on the list (`ui` / `ux`), whichever review raised them."""
        return [c for c in self._items(design, option) if c.get("source") in ("ui", "ux")]

    # -- screenshots -------------------------------------------------------------------------------

    def shots_state(self, number: int, option: str, version: str) -> ShotsState:
        record = self.b._record(number)
        design = self.b._design(record)
        self.b._version_dir(design, option, version)
        return self._shots_of(record, design, option, version)

    def _shots_of(self, record: RunRecord, design: Path, option: str, version: str) -> ShotsState:
        if (record.ticket, record.seq, option, version) in _SHOTS_ACTIVE:
            return ShotsState(status="running")
        index = read_index(design, option, version)
        if not index:
            return ShotsState()
        shots: list[Shot] = []
        for s in index.get("shots", []):
            try:
                shots.append(Shot(**s))
            except (TypeError, ValueError):
                continue
        status = index.get("status")
        return ShotsState(
            status=status if status in ("ok", "unavailable", "failed") else "failed", error=str(index.get("error", "")),
            shots=shots, made_at=str(index.get("made_at", "")), unreached=_unreached(shots),
        )

    def shot_overrides(self, design: Path, option: str) -> dict[str, str]:
        """The states the owner said need no screenshot: `"<screen>::<state>"` → reason."""
        data = ds.read_json(design / ds.SHOT_OVERRIDES_JSON, {}).get(option, {})
        return {str(k): str(v) for k, v in data.items() if isinstance(data, dict) and str(v).strip()}

    def missing_shots(self, design: Path, option: str, version: str) -> list[MissingShot]:
        """The states of the version's brief that no shot reached (the shots were taken: status ok), overrides aside."""
        found = unreached(read_index(design, option, version), plan_shots(self._brief_for(design, option, version)))
        return [MissingShot(screen=i.screen, state=i.state, why=why) for i, why in found or []]

    def _reached_shots(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        """The shots Finish would carry: the version's reached shots, with each approved screen's own approved ones."""
        shots = [s for s in read_index(design, option, version).get("shots", []) if isinstance(s, dict) and s.get("reached", True)]
        for screen, entry in da.approved(design, option).items():
            mine = [
                s for s in read_index(design, option, str(entry.get("version"))).get("shots", [])
                if isinstance(s, dict) and s.get("screen") == screen and s.get("reached", True)
            ]
            if mine:
                shots = [s for s in shots if s.get("screen") != screen] + mine
        return shots

    def _override_target(self, number: int, option: str, screen: str, state: str) -> tuple[RunRecord, Path]:
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._check_option(option)
        versions = self.b._versions(design, option)
        if not versions:
            raise BadPin("Nothing is built yet.")
        brief = self._brief_for(design, option, versions[-1])
        if not any(i.screen == screen and i.state == state for i in all_shot_items(brief)):
            raise BadPin(f"{_state_name(screen, state)} is not a state of the brief")
        return record, design

    def set_shot_override(self, number: int, option: str, screen: str, state: str, reason: str) -> FinishGate:
        """No screenshot is needed for this state: the reason (one line) goes into the generated ticket."""
        reason = _one_line(reason)
        if not reason:
            raise BadPin("give a reason")
        record, design = self._override_target(number, option, screen, state)
        data = ds.read_json(design / ds.SHOT_OVERRIDES_JSON, {})
        data.setdefault(option, {})[_override_key(screen, state)] = reason
        ds.write_json(design / ds.SHOT_OVERRIDES_JSON, data)
        return self._gate(record, design, option)

    def clear_shot_override(self, number: int, option: str, screen: str, state: str) -> FinishGate:
        record, design = self._override_target(number, option, screen, state)
        data = ds.read_json(design / ds.SHOT_OVERRIDES_JSON, {})
        data.get(option, {}).pop(_override_key(screen, state), None)
        ds.write_json(design / ds.SHOT_OVERRIDES_JSON, data)
        return self._gate(record, design, option)

    def take_shots(self, number: int, option: str, version: str) -> ShotsState:
        """Start taking the screenshots of a version in the background (again, when there are some): poll `shots_state`."""
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._check_option(option)
        self.b._version_dir(design, option, version)
        key = (record.ticket, record.seq, option, version)
        if key in _SHOTS_ACTIVE:
            return ShotsState(status="running")
        reviews = self._reviews(design, option, version, record)
        if reviews and reviews[-1].get("status") == "running":
            raise ReviewRunning("a review of this version is running: wait for it")
        self._begin_shots(key, design, option, version)
        return ShotsState(status="running")

    def ensure_shots(self, record: RunRecord, option: str, version: str) -> bool:
        """Take the screenshots of a version in the background when it has none (a pick, a restore, an Apply: they use no
        model and no budget). Does nothing when it has some, when they are being taken, or when a review of the version
        runs (that review takes them). A `failed` or `unavailable` pass counts as none, so a new pick tries again.
        Returns whether a pass was started."""
        design = self.b._design(record)
        self.b._version_dir(design, option, version)
        key = (record.ticket, record.seq, option, version)
        if key in _SHOTS_ACTIVE or has_shots(read_index(design, option, version)):
            return False
        reviews = self._reviews(design, option, version, record)
        if reviews and reviews[-1].get("status") == "running":
            return False
        self._begin_shots(key, design, option, version)
        return True

    def _begin_shots(self, key: tuple[str, int, str, str], design: Path, option: str, version: str) -> None:
        brief = self._brief_for(design, option, version)
        da.shots_begin(key)
        try:
            _spawn(self._shots_task(key, design, option, version, brief))
        except BaseException:
            da.shots_end(key)  # no task will end it
            raise
        self.studio.bus.run(key[0], key[1])  # the page sees "taking the screenshots" at once

    async def _shots_task(
        self, key: tuple[str, int, str, str], design: Path, option: str, version: str, brief: DesignBrief,
    ) -> None:
        try:
            await take_shots(design, option, version, brief)
        except Exception:  # noqa: BLE001 - take_shots reports its own failures; this is the unexpected rest
            log.exception("design: screenshots of %s/%s failed", option, version)
        finally:
            da.shots_end(key)
            self.studio.bus.run(key[0], key[1])  # the page sees the end of the pass

    # -- the review records ------------------------------------------------------------------------

    def _reviews(self, design: Path, option: str, version: str, record: RunRecord) -> list[dict[str, Any]]:
        """The reviews of a version; one `running` that this process does not run was interrupted (a restart)."""
        file = ds.review_file(design, option, version)
        if file is None:
            return []
        reviews = [r for r in ds.read_json(file, []) if isinstance(r, dict)]
        changed = False
        for r in reviews:
            if r.get("status") == "running" and (record.ticket, record.seq, option, version, str(r.get("id"))) not in _REVIEWS_ACTIVE:
                r["status"], r["error"] = "failed", "interrupted: mifal stopped while the review ran"
                changed = True
        if changed:
            ds.write_json(file, reviews)
        return reviews

    def _update(self, design: Path, option: str, version: str, rid: str, **changes: Any) -> None:
        file = ds.review_file(design, option, version)
        assert file is not None
        reviews = [r for r in ds.read_json(file, []) if isinstance(r, dict)]
        for r in reviews:
            if r.get("id") == rid:
                r.update(changes)
        ds.write_json(file, reviews)

    def _next_review_id(self, design: Path, option: str) -> str:
        top = 0
        for f in (design / "reviews").glob(f"{option}-v*.json"):
            for r in ds.read_json(f, []):
                rid = str(r.get("id", "")) if isinstance(r, dict) else ""
                if rid[1:].isdigit():
                    top = max(top, int(rid[1:]))
        return f"r{top + 1}"

    def review_state(self, number: int, option: str, version: str) -> ReviewState:
        record = self.b._sweep(self.b._record(number))
        design = self.b._design(record)
        self.b._check_option(option)
        self.b._version_dir(design, option, version)
        reviews = self._reviews(design, option, version, record)
        latest = reviews[-1] if reviews else None
        findings = [
            Pin(**p) for p in self._findings_of(design, option) if latest is not None and p.get("review") == latest.get("id")
        ]
        return ReviewState(
            review=ReviewInfo(**latest) if latest is not None else None, findings=findings,
            gate=self._gate(record, design, option), shots=self._shots_of(record, design, option, version),
            auto=aur.read_settings(design).auto_review,
        )

    # -- the finish gate ----------------------------------------------------------------------------

    def finish_gate(self, number: int, option: str) -> FinishGate:
        record = self.b._sweep(self.b._record(number))
        design = self.b._design(record)
        self.b._check_option(option)
        return self._gate(record, design, option)

    def _docs_plan(self, record: RunRecord, design: Path, option: str, version: str) -> dd.DocsPlan | None:
        """The docs PR's size as it would be written (WebP), cached per version (#1135). The encoding is slow: the routes
        run the gate in a thread, and a second call finds the cache. The size adds a fixed allowance for README, flows.json
        and spec.json; `collect` makes the exact check.
        None too when the size cannot be worked out: `collect` stays the hard stop."""
        try:
            sources = dd.shot_sources(design, option, version)
            if not sources:
                return None
            stats = tuple(sorted((k, p.stat().st_mtime_ns, p.stat().st_size) for k, p in sources.items()))
            other = dd.demo_bytes(design, option, version) + len(self.b._brief_text(design).encode()) + dd.OTHER_ALLOWANCE
            from . import design_finish as df  # MAX_DOCS_BYTES lives there (a lazy import: no cycle)

            limit = df.MAX_DOCS_BYTES
            key = (record.ticket, record.seq, option, version)
            fp = (stats, other, limit)
            with self._docs_lock:
                hit = self._docs_cache.get(key)
            if hit is not None and hit[0] == fp:
                return hit[1]
            plan = dd.docs_plan(sources, other, limit)
            with self._docs_lock:
                self._docs_cache[key] = (fp, plan)
            return plan
        except OSError as exc:
            log.warning("design gate: could not work out the docs size: %s", exc)
            return None

    def _gate(self, record: RunRecord, design: Path, option: str) -> FinishGate:
        """True when every screen is approved (or not needed), no approved change waits to be applied, no job or screenshots
        run, the open questions are answered and every approved shot is still on disk. A fresh review of the latest version
        is not required: the approvals and the screenshot diff cover later versions (#612). Findings nobody decided are
        carried into the tickets (`settle_for_finish`)."""
        versions = self.b._versions(design, option)
        if not versions:
            return FinishGate(blockers=["Nothing is built yet."], items=[GateItem(kind="not_built", message="Nothing is built yet.")])
        latest = versions[-1]
        blockers: list[str] = []
        items: list[GateItem] = []

        def add(kind: GateBlockerKind, message: str) -> None:
            blockers.append(message)
            items.append(GateItem(kind=kind, message=message))

        mine = self._findings_of(design, option)
        carried = sum(1 for p in mine if p.get("status") in ("proposed", "carried"))
        accepted = sum(1 for c in self._items(design, option) if c.get("status") == "approved")
        screens = self._screen_list(design, option, latest, record)
        unapproved = [x.screen for x in screens if x.status not in ("approved", "not needed")]
        if unapproved:
            add("unapproved",
                f"{len(unapproved)} screen{' is' if len(unapproved) == 1 else 's are'} not approved yet: " + ", ".join(unapproved)
                + ". Approve each screen (or mark it not needed)."
            )
        if accepted:
            add("apply",
                f"{accepted} approved change{'s' if accepted != 1 else ''} not applied yet: apply the changes first."
            )
        reviews = self._reviews(design, option, latest, record)
        if reviews and reviews[-1].get("status") == "running":
            add("review_running", "A review is running.")
        overrides = self.shot_overrides(design, option)
        approved_screens = da.frozen_screens(design, option)
        missing = [
            m for m in self.missing_shots(design, option, latest)
            if _override_key(m.screen, m.state) not in overrides and m.screen not in approved_screens
        ]
        if missing:
            add("missing_shots",
                f"{len(missing)} state{' has' if len(missing) == 1 else 's have'} no screenshot: "
                + ", ".join(_state_name(m.screen, m.state) for m in missing)
                + ". Retake the screenshots, rebuild the links, or override each with a reason."
            )
        plan = self._docs_plan(record, design, option, latest)
        docs_notice = ""
        if plan is not None and not plan.fits:
            add("docs_too_big",
                f"The docs PR would be {dd.mb(plan.light_total)} MB: over the {_df_limit() // (1024 * 1024)} MB limit even "
                "without the dark screenshots. Split the design."
            )
        elif plan is not None and plan.dark_dropped:
            docs_notice = f"Dark screenshots are not in the PR: the design was too big ({dd.mb(plan.total)} MB)"
        index = read_index(design, option, latest)
        brief = self._brief_for(design, option, latest)
        every = all_shot_items(brief) if brief.screens else []
        cap = design_shots.MAX_ITEMS
        if any(_override_key(i.screen, i.state) not in overrides for i in every[cap:]):
            add("too_many_states",
                f"the brief has {len(every)} states and the studio shoots at most {cap}: split the design or override the rest"
            )
        if index.get("status") == "ok":
            named = {(m.screen, m.state) for m in missing}
            planned = {(i.screen, i.state) for i in plan_shots(brief)}
            planned_screens = {i.screen for i in plan_shots(brief)}
            lacking = [
                r for r in shotless(build_requirements(brief, [], []), self._reached_shots(design, option, latest), overrides)
                if (r.screen, r.state or "") not in named
                and ((r.screen, r.state) in planned if r.state else r.screen in planned_screens)
            ]
            if lacking:
                add("requirement_shots",
                    f"{len(lacking)} requirement{' is' if len(lacking) == 1 else 's are'} marked verify: screenshot but "
                    f"{'has' if len(lacking) == 1 else 'have'} no screenshot: " + shotless_message(lacking)
                    + ". Retake the screenshots, or override each state with a reason."
                )
        shooting = any(k[:3] == (record.ticket, record.seq, option) for k in _SHOTS_ACTIVE)
        gone = [] if shooting else da.missing_files(design, option)  # a retake clears the folder: the files come back
        if gone:
            add("shots_gone", "The approved screenshots of " + ", ".join(gone) + " are gone: reopen and approve the screen again.")
        if shooting:
            add("shots_running", "Screenshots are being taken.")
        if self.b._running(record, option) is not None:
            add("job_running", "A build or change is running.")
        surface = coder_decides_surface(self.b._brief_text(design))
        if surface:
            add("surface",
                "The surface (a modal or a full window) is a design decision, not the coder's: choose one for "
                + "; ".join(f"“{q}”" for q in surface) + "."
            )
        open_questions = len(unanswered(self.b._brief_text(design)))
        if open_questions:
            add("questions",
                f"{open_questions} open question{' is' if open_questions == 1 else 's are'} unanswered: answer each, "
                "or leave it to the designer."
            )
        done = [r for r in reviews if r.get("status") == "done"]
        return FinishGate(
            can_finish=not blockers, open_questions=open_questions, review_version=latest if done else None,
            blockers=blockers, items=items, carried=carried, missing_shots=missing, unapproved=unapproved,
            overrides={_state_name(*k.split("::", 1)): v for k, v in overrides.items() if "::" in k},
            docs_bytes=None if plan is None else (plan.light_total if plan.dark_dropped else plan.total),
            dark_left_out=bool(docs_notice), docs_notice=docs_notice,
            open_assumptions=[Assumption(**a) for a in das.open_items(design, option)],
        )

    # -- approving a screen (#612) -------------------------------------------------------------------

    def _any_done_review(self, design: Path, option: str) -> bool:
        return any(
            isinstance(r, dict) and r.get("status") == "done"
            for f in (design / "reviews").glob(f"{option}-v*.json") for r in ds.read_json(f, [])
        )

    def _screen_list(self, design: Path, option: str, version: str, record: RunRecord) -> list[Any]:
        shots = self._shots_of(record, design, option, version)
        index = read_index(design, option, version)
        screens = da.screen_list(
            design, option, self._brief_for(design, option, version), index if shots.status != "running" else {},
            self.shot_overrides(design, option), self._any_done_review(design, option),
        )
        aur.badges(design, option, screens)
        return screens

    def screens(self, number: int, option: str) -> ScreensState:
        record = self.b._sweep(self.b._record(number))
        design = self.b._design(record)
        self.b._check_option(option)
        versions = self.b._versions(design, option)
        if not versions:
            return ScreensState()
        latest = versions[-1]
        shots_status, shots_error = self._option_shots(record, design, option, latest)
        reviews = self._reviews(design, option, latest, record)
        newest = reviews[-1] if reviews else {}
        return ScreensState(
            screens=self._screen_list(design, option, latest, record), version=latest,
            shots_status=shots_status, shots_error=shots_error, reviewed=self._any_done_review(design, option),
            review_running=newest.get("status") == "running",
            review_error=str(newest.get("error", "")) if newest.get("status") == "failed" else "",
            dropped=self._dropped(design, option),
        )

    def _option_shots(self, record: RunRecord, design: Path, option: str, version: str) -> tuple[ShotsStatus, str]:
        """What the Approve step knows about the screenshots of the newest version: `running` while any version of the
        option is being shot (the rule of `_screen_target`), `none` when there is no index (also after a restart that
        interrupted a pass: the index is written at the end), `failed` for a pass that took nothing."""
        if any(k[:3] == (record.ticket, record.seq, option) for k in _SHOTS_ACTIVE):
            return "running", ""
        index = read_index(design, option, version)
        if not index:
            return "none", ""
        status = index.get("status")
        if status == "ok":
            if has_shots(index):
                return "ok", ""
            return "failed", "the demo has nothing to shoot"
        return ("unavailable" if status == "unavailable" else "failed"), str(index.get("error", ""))

    def _screen_target(self, number: int, option: str, screen: str) -> tuple[RunRecord, Path, str]:
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._check_option(option)
        versions = self.b._versions(design, option)
        if not versions:
            raise BadPin("Nothing is built yet.")
        if self.b._running(record, option) is not None:
            raise OptionBusy("a build or change is running for this option")
        if any(k[:3] == (record.ticket, record.seq, option) for k in _SHOTS_ACTIVE):
            raise ShotsRunning("the screenshots are being taken: try again in a moment")
        return record, design, versions[-1]

    def approve_screen(self, number: int, option: str, req: ScreenRequest) -> ScreensState:
        """Approve every state of a screen on the latest version: it is frozen from now on. Its open changes (proposed or
        approved) are dropped or carried only when the request names exactly those ids: the owner saw that list (#1413)."""
        record, design, latest = self._screen_target(number, option, req.screen)
        mine = [
            c for c in dc.items(design, option)
            if c.get("status") in ("proposed", "approved") and da.screen_key({req.screen}, str(c.get("screen", ""))) is not None
        ]
        ids = {str(c.get("id")) for c in mine}
        if req.drop and req.carry:
            raise BadPin("drop the open changes or carry them, not both")
        listed = req.drop if req.drop is not None else req.carry
        if listed is not None:
            if set(listed) != ids or len(listed) != len(set(listed)):
                raise OpenChangesMoved("the open changes of this screen changed: look at the list again")
        elif req.leave_out_open and mine:
            raise OpenChangesMoved("name the changes you drop: look at the list of this screen first")
        elif any(c.get("status") == "approved" for c in mine):
            # the next Apply would fail on every item with screen_frozen
            raise BadPin("apply or reject the approved changes for this screen first")
        prior = da.raw_entry(design, option, req.screen)
        try:
            da.approve(design, option, latest, self._brief_for(design, option, latest), req.screen, self.shot_overrides(design, option))
        except da.ApprovalError as exc:
            raise BadPin(str(exc)) from exc
        if listed and req.drop is not None:
            batch = req.batch or "b" + uuid.uuid4().hex[:10]
            self._leave_out(number, design, option, req.screen, batch, prior, ids)
        elif listed:
            self._carry_open(number, design, option, ids)
        self.studio.bus.run(record.ticket, record.seq)
        return self.screens(number, option)

    def _leave_out(
        self, number: int, design: Path, option: str, screen: str, batch: str, prior: dict[str, Any] | None, ids: set[str],
    ) -> None:
        """The screen was approved with its open changes dropped (the owner confirmed the list): they are rejected
        ("approved as is"), so the list and the frozen screen agree. What they were is written to `drops.json` first (Undo),
        then one write and one `Decided:` line per change in the brief."""
        req = DecisionRequest(action="reject", reason=LEFT_OUT_REASON)
        data = dc.read(design)
        mine = [p for p in data.get(option, []) if isinstance(p, dict) and p.get("id") in ids and p.get("status") in ("proposed", "approved")]
        drops = ds.read_json(design / ds.DROPS_JSON, [])
        drops.append({
            "batch": batch, "option": option, "screen": screen, "at": now_iso(), "prior": prior,
            "changes": [{"id": p["id"], "status": p["status"], "reason": str(p.get("reason", ""))} for p in mine],
        })
        ds.write_json(design / ds.DROPS_JSON, drops)
        lines: list[str] = []
        for pin in mine:
            entry = self._decide_pin(pin, req)
            if entry is not None:
                lines.extend(entry[1])
        dc.write(design, data)
        if lines:
            self.studio.add_decisions(number, lines, DECIDED_HEADING)

    def _carry_open(self, number: int, design: Path, option: str, ids: set[str]) -> None:
        """Carry to dev: the open changes of the approved screen go to the build tickets (`## Carry into implementation`)."""
        req = DecisionRequest(action="carry")
        data = dc.read(design)
        lines: list[str] = []
        for pin in data.get(option, []):
            if isinstance(pin, dict) and pin.get("id") in ids and pin.get("status") in ("proposed", "approved"):
                entry = self._decide_pin(pin, req)
                if entry is not None:
                    lines.extend(entry[1])
        dc.write(design, data)
        if lines:
            self.studio.add_decisions(number, lines, CARRY_HEADING)

    def _dropped(self, design: Path, option: str) -> DroppedChanges | None:
        """The newest batch of this option that still has a change rejected "approved as is" (the line with Undo)."""
        records = [r for r in ds.read_json(design / ds.DROPS_JSON, []) if isinstance(r, dict) and r.get("option") == option]
        if not records:
            return None
        pins = {str(p.get("id")): p for p in dc.items(design, option)}

        def still(r: dict[str, Any]) -> int:
            return sum(
                1 for c in r.get("changes", [])
                if pins.get(str(c.get("id")), {}).get("status") == "rejected" and pins[str(c["id"])].get("reason") == LEFT_OUT_REASON
            )

        for batch in dict.fromkeys(str(r.get("batch")) for r in reversed(records)):
            mine = [r for r in records if r.get("batch") == batch]
            count = sum(still(r) for r in mine)
            if count:
                return DroppedChanges(batch=batch, count=count, screens=[str(r.get("screen")) for r in mine if still(r)])
        return None

    def undo_drop(self, number: int, option: str, batch: str) -> ScreensState:
        """Give back what an approval dropped: each change gets its old status and reason, the screens are open again and
        their lines leave the brief. A change the owner decided again since stays as it is. An unknown batch is a no-op."""
        record, design, _latest = self._screen_target(number, option, "")
        file = design / ds.DROPS_JSON
        records = ds.read_json(file, [])
        mine = [r for r in records if isinstance(r, dict) and r.get("batch") == batch and r.get("option") == option]
        if not mine:
            return self.screens(number, option)
        data = dc.read(design)
        pins = {str(p.get("id")): p for p in data.get(option, []) if isinstance(p, dict)}
        restored: list[dict[str, Any]] = []
        for r in mine:
            for c in r.get("changes", []):
                pin = pins.get(str(c.get("id")))
                if pin is not None and pin.get("status") == "rejected" and pin.get("reason") == LEFT_OUT_REASON:
                    text = str(pin.get("text", ""))
                    restored.append({"text": text})
                    pin["status"], pin["reason"] = str(c.get("status", "proposed")), str(c.get("reason", ""))
        dc.write(design, data)
        still_out = {
            str(p.get("text", "")) for p in pins.values()
            if p.get("status") == "rejected" and p.get("reason") == LEFT_OUT_REASON
        }
        lines = [
            ln for t in dict.fromkeys(r["text"] for r in restored) if t not in still_out
            for ln in (decided_line(t, LEFT_OUT_REASON), old_decided_line(t, LEFT_OUT_REASON))
        ]
        if lines:
            self.studio.remove_decisions(number, lines, DECIDED_HEADING)
        for r in mine:
            screen = str(r.get("screen"))
            if da.screen_key(da.approved(design, option), screen) is not None:
                da.restore_entry(design, option, screen, r.get("prior"))
        ds.write_json(file, [r for r in records if r not in mine])
        self.studio.bus.run(record.ticket, record.seq)
        return self.screens(number, option)

    def reopen_screen(self, number: int, option: str, req: ScreenRequest) -> ScreensState:
        record, design, _latest = self._screen_target(number, option, req.screen)
        try:
            da.reopen(design, option, req.screen)
        except da.ApprovalError as exc:
            raise BadPin(str(exc)) from exc
        self.studio.bus.run(record.ticket, record.seq)
        return self.screens(number, option)

    # -- starting a review --------------------------------------------------------------------------

    def start(self, number: int, option: str, version: str) -> ReviewInfo:
        """Start the two reviewers on the latest version. Returns the running review; the findings appear when it ends."""
        record = self.b._sweep(self.b._record(number))
        _parked_step(record)
        design = self.b._design(record)
        self.b._check_option(option)
        self.b._version_dir(design, option, version)
        versions = self.b._versions(design, option)
        if version != versions[-1]:
            raise NotLatest(f"the latest version is {versions[-1]}: only that one can be reviewed")
        if self.b._running(record, option) is not None:
            raise OptionBusy("a build or change is running for this option")
        reviews = self._reviews(design, option, version, record)
        if reviews and reviews[-1].get("status") == "running":
            raise ReviewRunning("a review of this version is already running")
        if remaining_usd(record) <= _EPS:
            raise StudioBudgetExceeded(
                f"the run budget of ${record.studio_budget_usd:.2f} is used up: the studio is paused; raise it to go on"
            )
        rid = self._next_review_id(design, option)
        info = ReviewInfo(id=rid, version=version, status="running", started_at=now_iso())
        file = ds.review_file(design, option, version)
        assert file is not None
        ds.write_json(file, [*reviews, info.model_dump()])
        key = (record.ticket, record.seq, option, version, rid)
        _REVIEWS_ACTIVE.add(key)
        _spawn(self._run(number, record, option, version, rid, key))
        self.studio.bus.run(record.ticket, record.seq)
        return info

    async def _run(
        self, number: int, record: RunRecord, option: str, version: str, rid: str, key: tuple[str, int, str, str, str],
    ) -> None:
        design = self.b._design(record)
        try:
            await self._review(number, record, design, option, version, rid)
        except Exception as exc:  # noqa: BLE001 - the review says failed with the reason; the cost of its jobs counts
            log.exception("design: review %s of %s/%s failed", rid, option, version)
            self._update(design, option, version, rid, status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
        finally:
            _REVIEWS_ACTIVE.discard(key)
            shutil.rmtree(self._docs_root(design, option, version, rid), ignore_errors=True)  # the review's copy of the documents
            self.studio.bus.run(record.ticket, record.seq)

    @staticmethod
    def _docs_root(design: Path, option: str, version: str, rid: str) -> Path:
        """Where a review reads the repo documents: a folder of its own (the review works inside the saved version)."""
        return design / "review-docs" / f"{option}-{version}-{rid}"

    def _reviewer(self, file: str) -> tuple[str | None, str, str]:
        """(agent file, system prompt, model): the repo's editable copy of the reviewer, else the packaged seed."""
        meta = load_agent_meta(self.project, file)
        if meta is not None:
            return file, meta.body, meta.model or REVIEW_MODEL
        text = (resources.files("mifal") / "seeds" / "agents" / file).read_text(encoding="utf-8")
        model = parse_frontmatter(text).get("model")
        return None, strip_frontmatter(text).strip(), model if isinstance(model, str) and model else REVIEW_MODEL

    def _earlier_findings(self, design: Path, option: str, rid: str) -> list[tuple[str, str, dict[str, Any]]]:
        """(review id, version, change) of every finding of the option's earlier reviews, newest first. A finding a later
        review raised again is the same item (bumped), so it is listed once."""
        out: list[tuple[str, str, dict[str, Any]]] = []
        for p in self._findings_of(design, option):
            review = str(p.get("review") or "")
            if review and review != rid and _review_no(review) < _review_no(rid):
                out.append((review, str(p.get("version") or ""), p))
        out.sort(key=lambda t: (_review_no(t[0]), _pin_no(str(t[2].get("id", "")))), reverse=True)
        return out

    def _previous_review(self, design: Path, option: str, rid: str) -> str | None:
        """The review before this one: the newest earlier review of the option that finished, whether or not it raised a
        finding (a round that found nothing is still the one the next compares with)."""
        top = 0
        for f in (design / "reviews").glob(f"{option}-v*.json"):
            for r in ds.read_json(f, []):
                if isinstance(r, dict) and r.get("status") == "done" and not r.get("nothing_changed") and _review_no(str(r.get("id", ""))) < _review_no(rid):
                    top = max(top, _review_no(str(r.get("id", ""))))
        return f"r{top}" if top else None

    def _last_real(self, design: Path, option: str, rid: str) -> tuple[str, str] | None:
        """(review id, version) of the newest earlier review of the option that finished and looked at the demo."""
        best: tuple[int, str, str] | None = None
        for f in (design / "reviews").glob(f"{option}-v*.json"):
            for r in ds.read_json(f, []):
                if not isinstance(r, dict) or r.get("status") != "done" or r.get("nothing_changed"):
                    continue
                n = _review_no(str(r.get("id", "")))
                if n < _review_no(rid) and (best is None or n > best[0]):
                    best = (n, str(r.get("id")), str(r.get("version") or f.stem.split("-", 1)[1]))
        return (best[1], best[2]) if best else None

    def _changed_screens(
        self, design: Path, option: str, old: str, new: str, shots: list[dict[str, Any]], old_base: Path | None = None,
    ) -> list[str]:
        """The screens with a shot that differs (screenshot diff) from the same shot of the version that was last reviewed.
        `old_base`: a folder to compare from instead of the old version's own (a version shot before #1377 is shot again)."""
        old_base = old_base or ds.shots_dir(design, option, old)
        new_base = ds.shots_dir(design, option, new)
        changed: list[str] = []
        for s in shots:
            key = ds.shot_key(str(s["viewport"]), str(s["theme"]), str(s["file"]))
            name = str(s["screen"])
            if name in changed:
                continue
            if da.shot_changed(old_base, new_base, key):
                changed.append(name)
        return changed

    def _history(self, design: Path, option: str, rid: str) -> list[str]:
        """The earlier reviews' findings and how each was decided, as bullet lines for the review prompt (capped)."""
        lines: list[str] = []
        size = 0
        for review, version, p in self._earlier_findings(design, option, rid)[:HISTORY_MAX_ENTRIES]:
            line = (
                f"- {review} · {version} · {p.get('severity') or 'should_fix'}: {_one_line(str(p.get('text', '')), 240)} "
                f"→ {_outcome(p)}"
            )
            if size + len(line) > HISTORY_MAX_CHARS:
                break
            lines.append(line)
            size += len(line) + 1
        return lines

    def _changes(self, design: Path, record: RunRecord, option: str, version: str, rid: str) -> list[str]:
        """What changed in the demo's files since the last version that a review saw (a unified diff, capped)."""
        versions = self.b._versions(design, option)
        before = versions[: versions.index(version) + 1] if version in versions else []
        last: tuple[str, str] | None = None
        for v in reversed(before):
            earlier = [r for r in self._reviews(design, option, v, record) if r.get("id") != rid and not r.get("nothing_changed")]
            if earlier:
                last = (v, str(earlier[-1].get("id")))
                break
        if last is None:
            return ["- (first review: nothing to compare)"]
        if last[0] == version:
            return [f"- (the demo is the same version as review {last[1]}: nothing changed in it)"]
        old, new = self.b._version_dir(design, option, last[0]), self.b._version_dir(design, option, version)

        def texts(base: Path) -> dict[str, list[str]]:
            files: dict[str, list[str]] = {}
            for p in sorted(base.rglob("*")):
                rel = p.relative_to(base)
                if p.is_file() and not p.is_symlink() and p.suffix in _DIFF_SUFFIXES and not any(x.startswith(".") for x in rel.parts):
                    try:
                        files[rel.as_posix()] = p.read_text(encoding="utf-8").splitlines()
                    except (OSError, UnicodeDecodeError):
                        continue
            return files

        a, b = texts(old), texts(new)
        diff: list[str] = []
        for name in sorted({*a, *b}):
            if a.get(name) != b.get(name):
                diff += difflib.unified_diff(a.get(name, []), b.get(name, []), f"{last[0]}/{name}", f"{version}/{name}", n=1, lineterm="")
        if not diff:
            return [f"- (no text file changed between {last[0]} and {version})"]
        cut = len(diff) > DIFF_MAX_LINES
        return [f"Diff of the demo's files, {last[0]} (last reviewed, {last[1]}) → {version}:", "", *diff[:DIFF_MAX_LINES],
                *([f"… ({len(diff) - DIFF_MAX_LINES} more lines)"] if cut else [])]

    def _prompt(
        self, agent: str, label: str, option: str, version: str, brief_md: str, shots: list[dict[str, Any]], root: Path,
        history: list[str] | None = None, changes: list[str] | None = None, first: bool = True,
        frozen: list[str] | None = None, attached: int = 0, documents: ddoc.Documents | None = None,
        docs_root: Path | None = None, assumptions: list[dict[str, Any]] | None = None,
    ) -> str:
        lines = [
            REVIEW_HEADER, "",
            f"Reviewer: {agent}", "",
            f"You are the {label} reviewer of option {option}, version {version} of a feature demo. Your working folder holds the "
            "demo's files (HTML, CSS, JS): read them as the code under review. There is no browser here and you cannot run "
            "anything: judge the screenshots below, and the code. "
            + (f"The first {attached} shots are attached to this message as images; open the others with the Read tool "
               "(it shows images). " if attached else "Open the screenshots with the Read tool (it shows images). ")
            + ("This is the first review of the option: every screen, every severity." if first else
               "This is a LATER round: the screens below are the ones that changed since the last review and are not "
               "approved. Report only what is wrong in them now (the diff below shows what changed)."), "",
            *([f"Approved screens, frozen: do not review or mention them: {', '.join(frozen)}.", ""] if frozen else []),
            "## Screenshots", "",
            "One per screen and state at 360 px wide (`360`), on an open foldable iPhone (`iphone-open`, 951 x 669 px: the "
            "desktop layout, but on a touch screen; light theme only) and on desktop (`desktop`), in the `light` and `dark` "
            "theme. The `360` and `iphone-open` shots are taken as a touch phone: styles under `@media (pointer: coarse)` apply. "
            "A shot marked *not reached: ignore* is the page as it opened: mifal checks that screens and states open "
            "from their links and tells the person itself, so never report a screen or state as unreachable. The demo's "
            "state switcher (marked `data-mifal-scaffold`) is mifal's scaffolding, not the design: it is hidden in the "
            "shots, and you never report it.", "",
        ]
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        names: dict[str, list[str]] = {}
        for s in shots:
            groups.setdefault((str(s.get("screen", "")), str(s.get("state", ""))), []).append(s)
            seen = names.setdefault(str(s.get("screen", "")), [])
            if s.get("state") and s["state"] not in seen:
                seen.append(str(s["state"]))
        for (screen, state), group in groups.items():
            lines.append(f"### {screen}" + (f" · {state}" if state else ""))
            for s in group:
                path = root / f"{s['viewport']}-{s['theme']}" / str(s["file"])
                lines.append(
                    f"- {s['viewport']} {s['theme']}: {path}" + ("" if s.get("reached", True) else "  (not reached: ignore)")
                )
            lines.append("")
        lines += [
            "## Names", "",
            "Write the `screen` and `state` of a finding exactly as in this list: not the `data-screen` value, not a shortened "
            "or re-cased form (a finding on a name that is not here is shown to the person as not on a known screen).",
            *[f"- screen “{screen}”" + (f"; states: {', '.join(f'“{st}”' for st in states)}" if states else "") for screen, states in names.items()], "",
            "## Coverage", "",
            "Open at least one desktop shot and one 360 shot of every screen listed above, and an `iphone-open` shot where "
            "one is listed (the first shot of each viewport is enough), and list what you opened in `shots_opened` (`screen` and `viewport`). On a phone a screen is "
            "often a single list: the desktop layout (columns, side panels) is only visible in the desktop shots. A review "
            "that saw no desktop shot is run again.", "",
            "## Earlier reviews", "",
            "Findings of earlier reviews of this option, newest first, and what happened to each. A person decided these: "
            "do not raise one again in other words unless it got worse (then say so).", "",
            *(history or ["- (none: this is the first review of this option)"]), "",
            "## What changed since the last reviewed version", "",
            *(changes or ["- (first review: nothing to compare)"]), "",
            "## Brief", "", brief_md.strip(), "",
            *rules.prompt_lines(documents if documents is not None else ddoc.Documents(), str(docs_root or "")),
            *das.prompt_lines(assumptions or []),
            "## Rules", "",
            "- Do not re-raise a finding listed under \"Earlier reviews\" (dismissed, carried, applied or still open) unless "
            "it got worse; focus on what changed since the last reviewed version and on what is new.",
            "- Items of the brief under \"Carry into implementation\" are known and left for implementation: do not raise them.",
            "- Review the demo against the brief and the checklist in your instructions; leave out anything under "
            "\"Out of scope\".",
            "- Lines of the brief that start with `Decided:` are findings the person already dismissed: never raise them again.",
            f"- At most {MAX_FINDINGS} findings, the most important first. Every finding names the shot it is about: the "
            "`screen` and `state` (as listed above), the `viewport` (`360`, `iphone-open` or `desktop`) and the `theme` (`light` or "
            "`dark`); a finding that names none of the listed shots is dropped. Where you can, add a `selector` of the element.",
            *([] if first else [
                "- Report only `blocking` and `should_fix` findings: nice-to-haves are dropped after the first round. "
                "Only what changed (the diff, the screens above): nothing else.",
            ]),
            "- A `selector` is a CSS selector of this tiny subset only: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined by "
            f"` > `. Use `{FALLBACK_SELECTOR}` when the finding is about the whole page.",
            "- `severity` is `blocking`, `should_fix` or `nice_to_have`; put a concrete suggestion in `fix`.", "",
            "## Answer", "",
            "Reply with the structured result: `summary` (two or three sentences on the demo as a whole), `findings` and, when "
            "documents are given above, `contradictions`.",
        ]
        return "\n".join(lines)

    async def _review(self, number: int, record: RunRecord, design: Path, option: str, version: str, rid: str) -> None:
        shots_key = (record.ticket, record.seq, option, version)
        await da.shots_wait(shots_key)  # a pick or an Apply may be taking them: use that pass, do not take them twice
        index = read_index(design, option, version)
        if not has_shots(index):
            da.shots_begin(shots_key)
            try:
                index = await take_shots(design, option, version, self._brief_for(design, option, version))
            finally:
                da.shots_end(shots_key)
        if not has_shots(index):
            self._update(
                design, option, version, rid, status="failed",
                error=f"no screenshots to review: {index.get('error') or 'the demo has nothing to shoot'}"[:500],
            )
            return
        root = ds.shots_dir(design, option, version)
        assert root is not None
        last = self._last_real(design, option, rid)
        first = last is None
        frozen = sorted(da.frozen_screens(design, option))
        every = list(dict.fromkeys(str(s["screen"]) for s in index["shots"]))
        scope = every
        if not first:
            with tempfile.TemporaryDirectory(prefix="mifal-design-base-") as tmp:
                base = await da.comparable_base(design, option, last[1], self._brief_for(design, option, last[1]), Path(tmp))  # type: ignore[index]
                changed = await asyncio.to_thread(
                    self._changed_screens, design, option, last[1], version, index["shots"], base,  # type: ignore[index]
                )
            scope = [n for n in changed if n not in frozen]
        if not scope:  # later round, nothing changed in an unapproved screen: no job, and the person is told
            self._update(
                design, option, version, rid, status="done", nothing_changed=True, previous=last[0] if last else None,
                scope=[], error="",
            )
            return
        in_scope = [s for s in index["shots"] if s["screen"] in scope]
        # the shots of the changed screens go into the prompt as images (a desktop shot of every screen first, then a 360 one)
        images: list[Path] = []
        if getattr(self.studio.agents, "supports_images", False):
            images = [shot_path(root, s) for s in coverage_first(in_scope)][:MAX_REVIEW_IMAGES]
        brief_md = self.b._brief_text(design)
        documents = await asyncio.to_thread(self.b._documents, number, brief_md)
        docs_root = self._docs_root(design, option, version, rid)
        if documents.files:
            await asyncio.to_thread(ddoc.write, documents, docs_root)
        wanted_docs = {str(docs_root / d.path): d.path for d in documents.files}
        read_docs: set[str] = set()
        turns, timeout, cap = REVIEW_LIMITS
        vdir = self.b._version_dir(design, option, version)
        history = self._history(design, option, rid)
        changes = self._changes(design, record, option, version, rid)
        begun: list[tuple[str, str | None, str, str, Any, Path]] = []
        try:
            for agent, file, label in REVIEWERS:
                fl, body, model = self._reviewer(file)
                prompt = self._prompt(
                    agent, label, option, version, brief_md, in_scope, root, history, changes, first=first, frozen=frozen,
                    attached=len(images), documents=documents, docs_root=docs_root, assumptions=das.items(design, option),
                )
                job, jdir = self.studio.begin_job(
                    number, kind="review", prompt=prompt, system_prompt=body, model=model, max_budget_usd=cap,
                    option=option, version=version,
                )
                _ACTIVE.add((record.ticket, record.seq, job.id))
                begun.append((agent, fl, body, prompt, job, jdir))
        except Exception:
            for _, _, _, _, job, _ in begun:
                self.studio.fail_job(number, record.seq, job.id, "the review could not start")
                _ACTIVE.discard((record.ticket, record.seq, job.id))
            raise
        self._update(design, option, version, rid, scope=scope, reviewers=[
            {"agent": a, "job": job.id, "status": "running", "error": ""} for a, _, _, _, job, _ in begun
        ])

        wanted = {str(root / ds.shot_key(s["viewport"], s["theme"], s["file"])) for s in in_scope}

        async def execute(fl: str | None, body: str, prompt: str, job: Any, jdir: Path, attach: list[Path]) -> Any:
            try:
                return await self.studio.execute_job(
                    number, record.seq, job, jdir, role="reviewer", agent_file=fl, cwd=vdir, tools=list(READ_ONLY_TOOLS),
                    system_prompt=body, prompt=prompt, max_turns=turns, timeout_s=timeout, effort=None,
                    output_schema=REVIEW_SCHEMA, read_dirs=[root, docs_root] if documents.files else [root], images=attach,
                )
            finally:
                _ACTIVE.discard((record.ticket, record.seq, job.id))
                if wanted_docs:
                    read_docs.update(wanted_docs[p] for p in opened_shots(jdir, set(wanted_docs)))

        def seen_of(jdir: Path, attach: list[Path]) -> set[str]:
            return {str(p) for p in attach} | opened_shots(jdir, wanted)

        opened: dict[str, set[str]] = {}

        async def one(fl: str | None, body: str, prompt: str, job: Any, jdir: Path, agent: str) -> Any:
            out = await execute(fl, body, prompt, job, jdir, images)
            if out[0].status != "succeeded":
                return out
            seen = seen_of(jdir, images)
            gaps = coverage_gaps(in_scope, root, seen)
            if (images or any(p in wanted for p in seen)) and not any(vp == "desktop" for _, vp in gaps):
                opened[agent] = seen
                return out
            # The reviewer saw no desktop shot of some screen (or opened none at all): the job is failed and run once
            # again with the missing shots attached and named.
            missing = [(sc, vp) for sc, vp in gaps if vp == "desktop"] or gaps
            screens = ", ".join(dict.fromkeys(sc for sc, _ in missing)) or "any screen"
            self.studio.fail_job(number, record.seq, job.id, NO_DESKTOP_OPENED.format(screens=screens) if any(p in wanted for p in seen) else NO_SHOT_OPENED)
            attach2, must = retry_shots(in_scope, root, images, missing, MAX_REVIEW_IMAGES)
            prompt2 = prompt + (
                "\n## Shots you must open\n\nOpen each of these shots with the Read tool before you answer. Your first "
                "review did not see some of them, and the others are not attached this time.\n\n"
            ) + "\n".join(f"- {n}" for n in must) + "\n"
            job2, jdir2 = self.studio.begin_job(
                number, kind="review", prompt=prompt2, system_prompt=body, model=job.model, max_budget_usd=cap,
                option=option, version=version,
            )
            _ACTIVE.add((record.ticket, record.seq, job2.id))
            out = await execute(fl, body, prompt2, job2, jdir2, attach2)
            if out[0].status == "succeeded":
                seen2 = seen_of(jdir2, attach2)
                gaps2 = [g for g in coverage_gaps(in_scope, root, seen2) if g[1] == "desktop"]
                if gaps2 or not any(p in wanted for p in seen2):
                    why = NO_DESKTOP_OPENED.format(screens=", ".join(dict.fromkeys(sc for sc, _ in gaps2))) if any(p in wanted for p in seen2) else NO_SHOT_OPENED
                    return self.studio.fail_job(number, record.seq, job2.id, why), None
                opened[agent] = seen2
            return out

        outcomes = await asyncio.gather(
            *[one(fl, body, prompt, job, jdir, agent) for agent, fl, body, prompt, job, jdir in begun], return_exceptions=True,
        )
        refs: list[dict[str, Any]] = []
        found: list[tuple[str, dict[str, Any]]] = []
        contradictions: list[tuple[str, dict[str, Any]]] = []
        summaries: dict[str, str] = {}
        for (agent, *_rest, job, _jdir), out in zip(begun, outcomes, strict=True):
            ref = {"agent": agent, "job": job.id, "status": "succeeded", "error": ""}
            if isinstance(out, BaseException):
                ref.update(status="failed", error=f"{type(out).__name__}: {out}"[:500])
            else:
                done, result = out if isinstance(out, tuple) else (out, None)
                ref["job"] = done.id
                structured = result.structured if result is not None and isinstance(result.structured, dict) else None
                if done.status != "succeeded":
                    ref.update(status="failed", error=done.error or "the reviewer's job failed")
                elif structured is None or not isinstance(structured.get("findings"), list):
                    ref.update(status="failed", error="the reviewer gave no structured findings")
                    self.studio.fail_job(number, record.seq, job.id, "the reviewer gave no structured findings")
                else:
                    summaries[agent] = _one_line(str(structured.get("summary", "")), 600)
                    found += [(agent, f) for f in structured["findings"][:MAX_FINDINGS] if isinstance(f, dict)]
                    listed = structured.get("contradictions")
                    contradictions += [
                        (agent, c) for c in (listed if isinstance(listed, list) else [])[:rules.MAX_CONTRADICTIONS] if isinstance(c, dict)
                    ]
            refs.append(ref)
        if all(r["status"] == "succeeded" for r in refs):
            stats = await self._add_findings(
                number, record, design, option, version, rid, found, index["shots"], in_scope=in_scope, first=first,
                contradictions=contradictions, documents=documents,
            )
            stats.update(rules.status(documents, read_docs, stats.pop("quoted", set())))
            names = {
                a: sorted(dict.fromkeys(f"{s['screen']} · {s['viewport']}" for s in in_scope if str(shot_path(root, s)) in seen))
                for a, seen in opened.items()
            }
            self._update(design, option, version, rid, status="done", reviewers=refs, summaries=summaries, opened=names, error="", **stats)
        else:
            failed = [f"{r['agent']}: {r['error']}" for r in refs if r["status"] != "succeeded"]
            self._update(design, option, version, rid, status="failed", reviewers=refs, error="; ".join(failed)[:500])

    @staticmethod
    def _contradiction_shot(
        c: dict[str, Any], in_scope: list[dict[str, Any]], frozen: Any, screens: dict[str, tuple[str, ...]] | None = None,
    ) -> dict[str, str] | None:
        """Where a contradiction goes. Its screen and state are first matched to the brief's names (`dsc.resolve`, as for a
        finding). None for a frozen (approved) screen. A name that matches no screen is kept as written, with its viewport and
        theme, so it shows as "Not on a known screen". Else the shot it names; else the first shot of its screen; else, for a
        known screen with no shot in scope, its resolved names; else the whole page (a contradiction with a document is kept even when its shot is unknown). `c` is already cut and redacted."""
        written = str(c.get("screen", ""))
        screen, state, known = dsc.resolve(screens or {}, frozen, written, str(c.get("state", "")))
        if screen and known and da.screen_key(frozen, screen) is not None:
            return None
        got = {"screen": screen, "state": state, "viewport": str(c.get("viewport", "")), "theme": str(c.get("theme", ""))}
        if screen and not known:
            return got
        if sc.names_shot({**c, "screen": screen, "state": state}, in_scope):
            return got
        mine = [s for s in in_scope if screen and da.screen_key({str(s["screen"])}, screen) is not None]
        if mine:
            s = mine[0]
            return {"screen": str(s["screen"]), "state": str(s.get("state", "")), "viewport": str(s["viewport"]), "theme": str(s["theme"])}
        if screen in (screens or {}):
            return got  # a known, open screen with no shot in this round's scope keeps the brief's name
        return {"screen": "", "state": "", "viewport": "", "theme": ""}

    # -- the merge step ---------------------------------------------------------------------------------

    def _merge_prompt(self, new: list[dict[str, Any]], existing: list[dict[str, Any]]) -> str:
        def where(c: dict[str, Any]) -> str:
            return " · ".join(x for x in (str(c.get("screen") or ""), str(c.get("state") or ""), str(c.get("viewport") or "")) if x) or "the page"

        lines = [
            MERGE_HEADER, "",
            "A design review raised the NEW findings below. The changes list of this option holds EXISTING items (open, "
            "decided and applied ones). Decide which new findings are the same point as an existing item, or as an "
            "earlier new finding. Two findings are the same when they are about the same screen, state and element and "
            "mean the same fix, however they are worded (a UI and a UX reviewer often raise one point twice). Match by "
            "meaning, not by shared words. When in doubt they are different.", "",
            "## Existing items", "",
            *([
                f"- {c['id']} · {c.get('status')} · {where(c)} · `{c.get('selector', 'body')}` · {_one_line(str(c.get('text', '')), 300)}"
                for c in existing
            ] or ["- (none)"]), "",
            "## New findings", "",
            *[f"- n{i} · {where(c)} · `{c.get('selector', 'body')}` · {_one_line(str(c['text']), 300)}" for i, c in enumerate(new)], "",
            "## Answer", "",
            "Reply with `matches`: one entry per new finding that repeats something, `new` = its number (the digits after "
            "`n`), `same_as` = the id of the existing item (`p3`) or `n<k>` of an EARLIER new finding. Leave out the findings "
            "that are new. Do not run anything.",
        ]
        return "\n".join(lines)

    async def _merge_job(
        self, number: int, record: RunRecord, option: str, version: str, new: list[dict[str, Any]],
        existing: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Ask the merge job. Returns `{"n<i>": "p3" | "n<k>"}` for the findings that repeat something; raises when the job
        does not give a usable answer (the caller falls back)."""
        prompt = self._merge_prompt(new, existing)
        turns, timeout, cap = MERGE_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="merge", prompt=prompt, system_prompt="", model=MERGE_MODEL, max_budget_usd=cap, option=option, version=version,
        )
        key = (record.ticket, record.seq, job.id)
        _ACTIVE.add(key)
        try:
            done, result = await self.studio.execute_job(
                number, record.seq, job, jdir, role="reviewer", agent_file=None, cwd=jdir, tools=[], system_prompt="",
                prompt=prompt, max_turns=turns, timeout_s=timeout, effort="low", output_schema=MERGE_SCHEMA,
            )
        finally:
            _ACTIVE.discard(key)
        structured = result.structured if result is not None and isinstance(result.structured, dict) else None
        if done.status != "succeeded" or structured is None or not isinstance(structured.get("matches"), list):
            raise DesignError(done.error or "the merge job gave no usable answer")
        ids = {str(c["id"]) for c in existing}
        out: dict[str, str] = {}
        for m in structured["matches"]:
            if not isinstance(m, dict) or not isinstance(m.get("new"), int) or not 0 <= m["new"] < len(new):
                continue
            target = str(m.get("same_as") or "").strip()
            earlier = target[1:].isdigit() and target[0] == "n" and int(target[1:]) < m["new"]
            if target in ids or earlier:
                out[f"n{m['new']}"] = target
        return out

    @staticmethod
    def _merge_by_words(new: list[dict[str, Any]], existing: list[dict[str, Any]]) -> dict[str, str]:
        """The fallback matcher: a finding repeats the first earlier one that shares enough of its words."""
        out: dict[str, str] = {}
        for i, c in enumerate(new):
            same = next((str(e["id"]) for e in existing if similarity(str(c["text"]), str(e.get("text", ""))) >= REPEAT_THRESHOLD), None)
            if same is None:
                same = next((f"n{j}" for j in range(i) if similarity(str(c["text"]), str(new[j]["text"])) >= REPEAT_THRESHOLD), None)
            if same is not None:
                out[f"n{i}"] = same
        return out

    async def _add_findings(
        self, number: int, record: RunRecord, design: Path, option: str, version: str, rid: str,
        found: list[tuple[str, dict[str, Any]]], shots: list[dict[str, Any]] | None = None,
        in_scope: list[dict[str, Any]] | None = None, first: bool = True,
        contradictions: list[tuple[str, dict[str, Any]]] | None = None, documents: ddoc.Documents | None = None,
    ) -> dict[str, Any]:
        """The findings join the option's changes list, after the merge step. A finding about an unreachable screen or
        state is no item: it is a warning (mifal's build, not the design). Returns the round's counts for the review
        record: new items, repeats that bumped an item, duplicates of a rejected item that were dropped, applied items
        that were reopened."""
        red = project_redactor(self.project)
        warnings: list[str] = []
        brief = self._brief_for(design, option, version)
        warnings.extend(duplicate_state_slugs(brief))
        warnings.extend(check_warnings(await load_facts(design, option, version, brief)))  # layout checks without a model (#1377)
        taken = [Shot(**{k: v for k, v in s.items() if k in Shot.model_fields}) for s in shots or []]
        for item in _unreached(taken):
            warnings.append(_unreached_warning(item, _why_of(taken, item["screen"], item["state"])))
        cands: list[dict[str, Any]] = []
        no_shot = skipped_nice = 0
        frozen = da.frozen_screens(design, option)
        screens = {sc_.name: tuple(sc_.states) for sc_ in brief.screens}
        for agent, f in found:
            summary = red.text(str(f.get("summary", ""))).strip()[:FINDING_CHARS]
            if not summary:
                continue
            if is_scaffold_finding(summary):
                warning = f"The reviewer could not reach a screen or state: {summary[:200]} (a build defect: retake the screenshots or ask the designer to fix the links)"
                if warning not in warnings:
                    warnings.append(warning)
                continue
            screen, state, known = dsc.resolve(
                screens, frozen, _one_line(red.text(str(f.get("screen", ""))), 120), _one_line(red.text(str(f.get("state", ""))), 120),
            )  # the brief's own name, however the reviewer wrote it (#1412)
            if in_scope is not None:  # a finding must name the shot it is about: by its resolved names, a name that is none of the brief's by viewport and theme only
                named = sc.names_shot({**f, "screen": screen, "state": state}, in_scope) if known else sc.names_viewport(f, in_scope)
                if not named:
                    no_shot += 1
                    continue
            if known and da.screen_key(frozen, screen) is not None:
                continue  # an approved screen is frozen: nobody reviews it
            if not first and f.get("severity") not in ("blocking", "should_fix"):
                skipped_nice += 1  # after round 1 the bar is higher: nice-to-haves are dropped (and counted)
                continue
            selector = str(f.get("selector", "")).strip()
            cands.append({
                "source": agent, "text": summary, "fix": red.text(str(f.get("fix", "")).strip())[:2000],
                "severity": f.get("severity") if f.get("severity") in SEVERITIES else "should_fix",
                "selector": selector if parse_selector(selector) is not None else FALLBACK_SELECTOR,
                "screen": screen, "state": state,
                "viewport": _one_line(str(f.get("viewport", "")), 20), "theme": _one_line(str(f.get("theme", "")), 20),
            })
        quoted: set[str] = set()
        valid, dropped_warnings = rules.candidates(contradictions or [], documents or ddoc.Documents())
        warnings.extend(dropped_warnings)
        for agent, c, document in valid:
            quoted.add(document)
            written = {k: _one_line(red.text(str(c.get(k, ""))), 120) for k in ("screen", "state", "viewport", "theme")}
            shot = self._contradiction_shot(written, in_scope or [], frozen, screens)
            if shot is None:
                continue  # an approved screen is frozen: nobody reviews it
            selector = str(c.get("selector", "")).strip()
            cands.append({
                "source": agent, "text": red.text(rules.text_of(c, document))[:FINDING_CHARS],
                "fix": red.text(str(c.get("fix", "")).strip())[:2000], "severity": "should_fix",
                "selector": selector if parse_selector(selector) is not None else FALLBACK_SELECTOR, **shot,
            })
        snapshot = dc.read(design).get(option, [])
        merge = ""
        matches: dict[str, str] = {}
        failed = False
        if cands and (snapshot or len(cands) > 1):
            try:
                matches, merge = await self._merge_job(number, record, option, version, cands, snapshot), "ai"
            except Exception as exc:  # noqa: BLE001 - a failed merge never blocks a review: the word matcher does the job
                log.warning("design: the merge job of review %s failed (%s: %s): word overlap instead", rid, type(exc).__name__, exc)
                failed = True
        # Read again after the await (no await from here to the write): a decision, pin or chat item made while the
        # merge job ran must survive. The matches are keyed by item id, so they apply to the fresh list.
        data = dc.read(design)
        existing = data.setdefault(option, [])
        if failed:
            matches, merge = self._merge_by_words(cands, existing), "fallback"
        by_id = {str(c["id"]): c for c in existing}
        number_ = dc.next_number(data)
        made: dict[int, dict[str, Any]] = {}
        new = bumped = dropped = reopened = 0

        def resolve(i: int) -> tuple[str, int | str]:
            """The item a new finding ends up on: ("item", id) or ("new", index of the finding that made it)."""
            seen = set()
            while f"n{i}" in matches and i not in seen:
                seen.add(i)
                target = matches[f"n{i}"]
                if target.startswith("p"):
                    return "item", target
                i = int(target[1:])
            return "new", i

        for i, c in enumerate(cands):
            kind, ref = resolve(i)
            item = by_id.get(str(ref)) if kind == "item" else made.get(int(ref)) if int(ref) != i else None
            if item is None:  # a new item
                item = {**Pin(
                    id=f"p{number_}", status="proposed", source=c["source"], created_at=now_iso(), review=rid, version=version,
                    **{k: c[k] for k in ("text", "fix", "severity", "selector", "screen", "state", "viewport", "theme")},
                ).model_dump()}
                number_ += 1
                made[i] = item
                existing.append(item)
                by_id[item["id"]] = item
                new += 1
                continue
            if item.get("status") == "rejected":
                dropped += 1  # decided before: never raised again
                continue
            item["bumps"] = int(item.get("bumps", 0)) + 1
            notes = [*item.get("notes", []), _one_line(c["text"], NOTE_CHARS)]
            item["notes"] = notes[-MAX_NOTES:]
            if SEVERITIES.index(c["severity"]) < SEVERITIES.index(item.get("severity") or "should_fix") and item.get("status") != "applied":
                item["severity"] = c["severity"]  # raised again as worse
            if item.get("status") == "applied":
                item["status"], item["reason"] = "proposed", f"raised again after {item.get('applied_in') or item.get('version') or version}"
                item["severity"] = c["severity"]
                reopened += 1
            else:
                bumped += 1
        dc.write(design, data)
        return {
            "findings": new, "bumped": bumped, "dropped": dropped, "reopened": reopened, "merge": merge,
            "previous": self._previous_review(design, option, rid), "warnings": warnings,
            "no_shot": no_shot, "skipped_nice": skipped_nice, "quoted": quoted,
        }

    # -- approve, reject or carry ---------------------------------------------------------------------

    def _decide_pin(
        self, pin: dict[str, Any], req: DecisionRequest | BulkDecisionRequest, frozen: set[str] | None = None,
    ) -> tuple[str, list[str], bool] | None:
        """Apply a decision to one change dict. Returns (brief heading, lines, remove) for the brief, or None (approve).
        `remove` is true for reopen: the lines (as they may have been written) are taken out of the brief."""
        if req.action == "reopen":
            if pin["status"] not in ("carried", "rejected"):
                raise PinClosed(f"a change that is {pin['status']} cannot be reopened")
            old = str(pin.get("reason", ""))
            if pin["status"] == "rejected":
                text = str(pin.get("text", ""))  # the line may be in the form before #1155: take both out
                out = (DECIDED_HEADING, [decided_line(text, old), old_decided_line(text, old)], True)
            else:
                base = _carry_line(pin)
                out = (CARRY_HEADING, [base + f" — note: {old}"] if old else [base], True)
                if old:
                    out[1].append(base)  # Finish carried it without the note
            pin["status"], pin["reason"] = "proposed", ""
            return out
        if pin["status"] not in ("proposed", "approved"):
            raise PinClosed(f"a change that is {pin['status']} cannot be decided")
        red = project_redactor(self.project)
        reason = red.text(_one_line(req.reason.strip(), 200))
        if req.action == "approve":
            hit = da.screen_key(frozen or set(), str(pin.get("screen", "")))
            if hit is not None:
                raise ScreenFrozen(f"{pin.get('id')} is about {hit}, which is approved: reopen the screen first")
            pin["status"] = "approved"
            return None
        if req.action == "reject":
            pin["status"], pin["reason"] = "rejected", reason
            return DECIDED_HEADING, [decided_line(str(pin.get("text", "")), reason)], False
        pin["status"], pin["reason"] = "carried", reason
        return CARRY_HEADING, [_carry_line(pin) + (f" — note: {reason}" if reason else "")], False

    @staticmethod
    def _check_reason(req: DecisionRequest | BulkDecisionRequest) -> None:
        if req.action == "reject" and (not req.reason.strip() or len(req.reason.strip().splitlines()) != 1):
            raise BadPin("say why in one line")

    def decide(self, number: int, option: str, version: str, pin_id: str, req: DecisionRequest) -> Pin:
        """Approve a change (the next Apply sends it), reject it with a one-line reason (written into the brief's
        `## Decided`) or carry it (not now: written under `## Carry into implementation`)."""
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._version_dir(design, option, version)
        data = dc.read(design)
        pin = next((p for p in data.get(option, []) if p.get("id") == pin_id), None)
        if pin is None:
            raise NotFound("no such change")
        self._check_reason(req)
        entry = self._decide_pin(pin, req, da.frozen_screens(design, option))
        dc.write(design, data)
        if entry is not None:
            if entry[2]:
                self.studio.remove_decisions(number, entry[1], entry[0])
            else:
                self.studio.add_decision(number, entry[1][0], entry[0])
        return Pin(**pin)

    def decide_many(self, number: int, option: str, version: str, req: BulkDecisionRequest) -> BulkDecisionResult:
        """Decide several changes at once (one write, one brief update, one reason). One that cannot be decided is listed
        in `skipped` with the reason; the others are decided."""
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._version_dir(design, option, version)
        self._check_reason(req)
        data = dc.read(design)
        by_id = {p.get("id"): p for p in data.get(option, []) if isinstance(p, dict)}
        result = BulkDecisionResult()
        lines: dict[str, list[str]] = {}
        removals: dict[str, list[str]] = {}
        for pin_id in dict.fromkeys(req.pin_ids):
            pin = by_id.get(pin_id)
            if pin is None:
                result.skipped.append({"id": pin_id, "error": "no such change"})
                continue
            try:
                entry = self._decide_pin(pin, req, da.frozen_screens(design, option))
            except (BadPin, PinClosed, ScreenFrozen) as exc:
                result.skipped.append({"id": pin_id, "error": str(exc)})
                continue
            if entry is not None:
                (removals if entry[2] else lines).setdefault(entry[0], []).extend(entry[1])
            result.decided.append(Pin(**pin))
        dc.write(design, data)
        for heading, texts in lines.items():
            self.studio.add_decisions(number, texts, heading)
        for heading, texts in removals.items():
            self.studio.remove_decisions(number, texts, heading)
        return result

    # -- what Finish carries into the tickets ----------------------------------------------------------

    def _undecided_carry(self, design: Path, record: RunRecord, option: str) -> tuple[str, list[dict[str, Any]]] | None:
        """(latest version, the undecided findings of the list), or None when nothing is built. The screens are approved,
        so what nobody decided is carried: a fresh review of the latest version is not required (#612)."""
        versions = self.b._versions(design, option)
        if not versions:
            return None
        return versions[-1], [p for p in self._findings_of(design, option) if p.get("status") == "proposed"]

    def carry_lines(self, number: int, option: str) -> list[str]:
        """Read only: what Finish would carry that the brief does not hold yet (undecided non-blocking findings)."""
        record = self.b._record(number)
        design = self.b._design(record)
        found = self._undecided_carry(design, record, option)
        return [_carry_line(p) for p in found[1]] if found else []

    def settle_for_finish(self, number: int, option: str) -> None:
        """Finish: the undecided non-blocking findings of the list become `carried` and go under `## Carry into
        implementation` in the brief. Safe to run again."""
        record = self.b._record(number)
        design = self.b._design(record)
        found = self._undecided_carry(design, record, option)
        if not found or not found[1]:
            return
        ids = {p.get("id") for p in found[1]}
        data = dc.read(design)
        lines = []
        for p in data.get(option, []):
            if p.get("id") in ids:
                p["status"], p["reason"] = "carried", "carried at finish"
                lines.append(_carry_line(p))
        dc.write(design, data)
        self.studio.add_decisions(number, lines, CARRY_HEADING)
