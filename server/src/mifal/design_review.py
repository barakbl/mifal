"""Screenshots, the UI/UX review of a demo version and the finish gate (docs/design-studio.md).

    shots     Chromium renders every screen x state at 360 px and desktop, light and dark (design_shots.py)
    review    the seed reviewers `agent-ui` and `agent-ux` read the screenshots, the demo code and the brief and
              answer with findings; two studio jobs of kind `review`, run in parallel
    findings  pins on the reviewed version (`source` ui / ux, a severity, status `proposed`)
    decide    accept (the pin opens: the next change request carries it) or dismiss with a one-line reason, which is
              written into the brief as "Decided: ..." so the dev workflow's reviewers do not raise it again
    gate      "Finish design" needs a complete review of the latest version with every finding decided

The reviewers have no browser: the images reach them through the Read tool (it shows PNGs). A review is a background
task like a build; its jobs count toward the run budget and `_sweep` frees the hold of an interrupted one."""

from __future__ import annotations

import asyncio
import logging
from importlib import resources
from pathlib import Path
from typing import Any

from .agents import load_agent_meta, parse_frontmatter, strip_frontmatter
from .design_brief import parse_brief_markdown
from .design_build import (
    _ACTIVE, BadPin, DesignBuilder, DesignError, NotFound, NotLatest, OptionBusy, PinClosed, _next_pin_number, _spawn,
)
from .design_selector import parse_selector
from .design_shots import read_index, take_shots
from .runtime import design_state as ds
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.runindex import now_iso
from .schemas import DecisionRequest, DesignBrief, FinishGate, Pin, ReviewInfo, ReviewState, RunRecord, Shot, ShotsState
from .studio import _EPS, StudioBudgetExceeded, _parked_step, remaining_usd

log = logging.getLogger("mifal.design_review")

REVIEW_HEADER = "# Design review"
REVIEW_MODEL = "claude-sonnet-5-5"
#: (pin source, agent file, what the person calls it)
REVIEWERS = (("ui", "agent-ui.md", "UI"), ("ux", "agent-ux.md", "UX"))
#: (max turns, timeout s, cost cap USD) of each reviewer
REVIEW_LIMITS = (20, 600, 1.5)
MAX_FINDINGS = 15
SEVERITIES = ("blocking", "should_fix", "nice_to_have")
FALLBACK_SELECTOR = "body"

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
                "viewport": {"type": "string"},
                "selector": {"type": "string"},
            },
            "required": ["severity", "summary"],
        }},
    },
    "required": ["summary", "findings"],
}

#: (ticket, seq, option, version) whose screenshots are being taken by this process
_SHOTS_ACTIVE: set[tuple[str, int, str, str]] = set()
#: (ticket, seq, option, version, review id) of the reviews this process runs; a `running` one outside it was interrupted
_REVIEWS_ACTIVE: set[tuple[str, int, str, str, str]] = set()


class ReviewRunning(DesignError):
    reason = "review_running"


class ShotsRunning(DesignError):
    reason = "shots_running"


def _one_line(text: str, limit: int = 200) -> str:
    return " ".join(text.split())[:limit]


class DesignReview:
    """Companion of `DesignBuilder`: it shares its run, folders and background-task bookkeeping."""

    def __init__(self, builder: DesignBuilder) -> None:
        self.b = builder
        self.studio = builder.studio
        self.project = builder.project

    # -- context ---------------------------------------------------------------------------------

    def _brief_for(self, design: Path, option: str, version: str) -> DesignBrief:
        """The brief the version was made from (else the current one)."""
        snap = ds.brief_snapshot_file(design, option, version)
        text = snap.read_text(encoding="utf-8") if snap is not None and snap.is_file() else self.b._brief_text(design)
        return parse_brief_markdown(text)

    def _pins(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        pins = ds.read_json(design / ds.PINS_JSON, {}).get(option, {}).get(version, [])
        return [p for p in pins if isinstance(p, dict)]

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
            shots=shots, made_at=str(index.get("made_at", "")),
        )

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
        brief = self._brief_for(design, option, version)
        _SHOTS_ACTIVE.add(key)
        _spawn(self._shots_task(key, design, option, version, brief))
        return ShotsState(status="running")

    async def _shots_task(
        self, key: tuple[str, int, str, str], design: Path, option: str, version: str, brief: DesignBrief,
    ) -> None:
        try:
            await take_shots(design, option, version, brief)
        except Exception:  # noqa: BLE001 - take_shots reports its own failures; this is the unexpected rest
            log.exception("design: screenshots of %s/%s failed", option, version)
        finally:
            _SHOTS_ACTIVE.discard(key)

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
            Pin(**p) for p in self._pins(design, option, version)
            if latest is not None and p.get("review") == latest.get("id") and p.get("source", "user") != "user"
        ]
        return ReviewState(
            review=ReviewInfo(**latest) if latest is not None else None, findings=findings,
            gate=self._gate(record, design, option), shots=self._shots_of(record, design, option, version),
        )

    # -- the finish gate ----------------------------------------------------------------------------

    def finish_gate(self, number: int, option: str) -> FinishGate:
        record = self.b._sweep(self.b._record(number))
        design = self.b._design(record)
        self.b._check_option(option)
        return self._gate(record, design, option)

    def _gate(self, record: RunRecord, design: Path, option: str) -> FinishGate:
        """True only when the newest review of the latest version is complete and none of its findings is undecided
        (a finding that was accepted but not applied yet is undecided work: applying makes a new version, which is
        then reviewed again)."""
        versions = self.b._versions(design, option)
        if not versions:
            return FinishGate(blockers=["Nothing is built yet."])
        latest = versions[-1]
        blockers: list[str] = []
        reviews = self._reviews(design, option, latest, record)
        review = reviews[-1] if reviews else None
        if review is None:
            earlier = any(self._reviews(design, option, v, record) for v in versions[:-1])
            blockers.append(
                "The demo changed after the last review: review it again." if earlier else "No review yet: press Review."
            )
        elif review.get("status") == "running":
            blockers.append("A review is running.")
        elif review.get("status") != "done":
            blockers.append("The last review did not finish: run it again.")
        else:
            mine = [p for p in self._pins(design, option, latest) if p.get("review") == review.get("id")]
            todo = sum(1 for p in mine if p.get("status") == "proposed")
            accepted = sum(1 for p in mine if p.get("status") == "open")
            if todo:
                blockers.append(f"{todo} finding{'s' if todo != 1 else ''} not decided yet: accept or dismiss each.")
            if accepted:
                blockers.append(
                    f"{accepted} accepted finding{'s' if accepted != 1 else ''} not applied yet: apply the changes, then review again."
                )
        if (record.ticket, record.seq, option, latest) in _SHOTS_ACTIVE:
            blockers.append("Screenshots are being taken.")
        if self.b._running(record, option) is not None:
            blockers.append("A build or change is running.")
        return FinishGate(
            can_finish=not blockers, review_version=latest if review is not None and review.get("status") == "done" else None,
            blockers=blockers,
        )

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
        if (record.ticket, record.seq, option, version) in _SHOTS_ACTIVE:
            raise ShotsRunning("the screenshots are being taken: try again in a moment")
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
            self.studio.bus.run(record.ticket, record.seq)

    def _reviewer(self, file: str) -> tuple[str | None, str, str]:
        """(agent file, system prompt, model): the repo's editable copy of the reviewer, else the packaged seed."""
        meta = load_agent_meta(self.project, file)
        if meta is not None:
            return file, meta.body, meta.model or REVIEW_MODEL
        text = (resources.files("mifal") / "seeds" / "agents" / file).read_text(encoding="utf-8")
        model = parse_frontmatter(text).get("model")
        return None, strip_frontmatter(text).strip(), model if isinstance(model, str) and model else REVIEW_MODEL

    def _prompt(
        self, agent: str, label: str, option: str, version: str, brief_md: str, shots: list[dict[str, Any]], root: Path,
    ) -> str:
        lines = [
            REVIEW_HEADER, "",
            f"Reviewer: {agent}", "",
            f"You are the {label} reviewer of option {option}, version {version} of a feature demo. Your working folder holds the "
            "demo's files (HTML, CSS, JS): read them as the code under review. There is no browser here and you cannot run "
            "anything: judge the screenshots below by opening them with the Read tool (it shows images), and the code.", "",
            "## Screenshots", "",
            "One per screen and state at 360 px wide (`360`) and desktop (`desktop`), in the `light` and `dark` theme. "
            "A shot marked *not reached* is the page as it opened: the demo did not show that screen or state from its "
            "link, which is itself a finding.", "",
        ]
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for s in shots:
            groups.setdefault((str(s.get("screen", "")), str(s.get("state", ""))), []).append(s)
        for (screen, state), group in groups.items():
            lines.append(f"### {screen}" + (f" · {state}" if state else ""))
            for s in group:
                path = root / f"{s['viewport']}-{s['theme']}" / str(s["file"])
                lines.append(
                    f"- {s['viewport']} {s['theme']}: {path}" + ("" if s.get("reached", True) else "  (not reached)")
                )
            lines.append("")
        lines += [
            "## Brief", "", brief_md.strip(), "",
            "## Rules", "",
            "- Review the demo against the brief and the checklist in your instructions; leave out anything under "
            "\"Out of scope\".",
            "- Lines of the brief that start with `Decided:` are findings the person already dismissed: never raise them again.",
            f"- At most {MAX_FINDINGS} findings, the most important first; each names the `screen` and `state` it is about "
            "(as in the brief), the `viewport` (`360` or `desktop`) and, where you can, a `selector` of the element.",
            "- A `selector` is a CSS selector of this tiny subset only: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined by "
            f"` > `. Use `{FALLBACK_SELECTOR}` when the finding is about the whole page.",
            "- `severity` is `blocking`, `should_fix` or `nice_to_have`; put a concrete suggestion in `fix`.", "",
            "## Answer", "",
            "Reply with the structured result: `summary` (two or three sentences on the demo as a whole) and `findings`.",
        ]
        return "\n".join(lines)

    async def _review(self, number: int, record: RunRecord, design: Path, option: str, version: str, rid: str) -> None:
        shots_key = (record.ticket, record.seq, option, version)
        index = read_index(design, option, version)
        if index.get("status") != "ok" or not index.get("shots"):
            _SHOTS_ACTIVE.add(shots_key)
            try:
                index = await take_shots(design, option, version, self._brief_for(design, option, version))
            finally:
                _SHOTS_ACTIVE.discard(shots_key)
        if index.get("status") != "ok" or not index.get("shots"):
            self._update(
                design, option, version, rid, status="failed",
                error=f"no screenshots to review: {index.get('error') or 'the demo has nothing to shoot'}"[:500],
            )
            return
        root = ds.shots_dir(design, option, version)
        assert root is not None
        brief_md = self.b._brief_text(design)
        turns, timeout, cap = REVIEW_LIMITS
        vdir = self.b._version_dir(design, option, version)
        begun: list[tuple[str, str | None, str, str, Any, Path]] = []
        try:
            for agent, file, label in REVIEWERS:
                fl, body, model = self._reviewer(file)
                prompt = self._prompt(agent, label, option, version, brief_md, index["shots"], root)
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
        self._update(design, option, version, rid, reviewers=[
            {"agent": a, "job": job.id, "status": "running", "error": ""} for a, _, _, _, job, _ in begun
        ])

        async def one(fl: str | None, body: str, prompt: str, job: Any, jdir: Path) -> Any:
            try:
                return await self.studio.execute_job(
                    number, record.seq, job, jdir, role="reviewer", agent_file=fl, cwd=vdir, tools=list(READ_ONLY_TOOLS),
                    system_prompt=body, prompt=prompt, max_turns=turns, timeout_s=timeout, effort=None,
                    output_schema=REVIEW_SCHEMA, read_dirs=[root],
                )
            finally:
                _ACTIVE.discard((record.ticket, record.seq, job.id))

        outcomes = await asyncio.gather(
            *[one(fl, body, prompt, job, jdir) for _, fl, body, prompt, job, jdir in begun], return_exceptions=True,
        )
        refs: list[dict[str, Any]] = []
        found: list[tuple[str, dict[str, Any]]] = []
        summaries: dict[str, str] = {}
        for (agent, *_rest, job, _jdir), out in zip(begun, outcomes, strict=True):
            ref = {"agent": agent, "job": job.id, "status": "succeeded", "error": ""}
            if isinstance(out, BaseException):
                ref.update(status="failed", error=f"{type(out).__name__}: {out}"[:500])
            else:
                done, result = out
                structured = result.structured if result is not None and isinstance(result.structured, dict) else None
                if done.status != "succeeded":
                    ref.update(status="failed", error=done.error or "the reviewer's job failed")
                elif structured is None or not isinstance(structured.get("findings"), list):
                    ref.update(status="failed", error="the reviewer gave no structured findings")
                    self.studio.fail_job(number, record.seq, job.id, "the reviewer gave no structured findings")
                else:
                    summaries[agent] = _one_line(str(structured.get("summary", "")), 600)
                    found += [(agent, f) for f in structured["findings"][:MAX_FINDINGS] if isinstance(f, dict)]
            refs.append(ref)
        if all(r["status"] == "succeeded" for r in refs):
            self._add_findings(design, option, version, rid, found)
            self._update(design, option, version, rid, status="done", reviewers=refs, summaries=summaries, error="")
        else:
            failed = [f"{r['agent']}: {r['error']}" for r in refs if r["status"] != "succeeded"]
            self._update(design, option, version, rid, status="failed", reviewers=refs, error="; ".join(failed)[:500])

    def _add_findings(self, design: Path, option: str, version: str, rid: str, found: list[tuple[str, dict[str, Any]]]) -> None:
        """The findings become pins on the reviewed version. Those of an older review that nobody decided are closed."""
        red = project_redactor(self.project)
        data = ds.read_json(design / ds.PINS_JSON, {})
        pins = data.setdefault(option, {}).setdefault(version, [])
        for p in pins:
            if p.get("review") not in (None, rid) and p.get("status") == "proposed":
                p["status"], p["reason"] = "lost", f"replaced by review {rid}"
        number = _next_pin_number(data)
        for agent, f in found:
            summary = _one_line(red.text(str(f.get("summary", ""))), 400)
            if not summary:
                continue
            where = " · ".join(x for x in (str(f.get("screen", "")).strip(), str(f.get("state", "")).strip(), str(f.get("viewport", "")).strip()) if x)
            selector = str(f.get("selector", "")).strip()
            severity = f.get("severity") if f.get("severity") in SEVERITIES else "should_fix"
            pins.append(Pin(
                id=f"p{number}", selector=selector if parse_selector(selector) is not None else FALLBACK_SELECTOR,
                text=summary + (f" ({_one_line(red.text(where), 120)})" if where else ""), status="proposed",
                created_at=now_iso(), source=agent, severity=severity, review=rid,  # type: ignore[arg-type]
                fix=red.text(str(f.get("fix", "")).strip())[:1000],
            ).model_dump())
            number += 1
        ds.write_json(design / ds.PINS_JSON, data)

    # -- accept or dismiss -------------------------------------------------------------------------

    def decide(self, number: int, option: str, version: str, pin_id: str, req: DecisionRequest) -> Pin:
        """Accept a finding (it joins the next change request) or dismiss it with a one-line reason (written into the brief)."""
        record = self.b._record(number)
        _parked_step(record)
        design = self.b._design(record)
        self.b._version_dir(design, option, version)
        data = ds.read_json(design / ds.PINS_JSON, {})
        pin = next((p for p in data.get(option, {}).get(version, []) if p.get("id") == pin_id), None)
        if pin is None:
            raise NotFound("no such pin")
        if pin.get("source", "user") == "user":
            raise BadPin("only review findings are accepted or dismissed")
        reason = req.reason.strip()
        if req.action == "dismiss" and (not reason or len(reason.splitlines()) != 1):
            raise BadPin("say why in one line")
        if pin["status"] not in ("proposed", "open"):
            raise PinClosed(f"a finding that is {pin['status']} cannot be decided")
        if req.action == "accept":
            pin["status"] = "open"
        else:
            red = project_redactor(self.project)
            pin["status"], pin["reason"] = "dismissed", red.text(reason)
            ds.write_json(design / ds.PINS_JSON, data)
            self.studio.add_decision(
                number, f"Decided: {_one_line(str(pin.get('text', '')), 200)} — dismissed: {_one_line(red.text(reason), 200)}",
            )
        ds.write_json(design / ds.PINS_JSON, data)
        return Pin(**pin)
